# SPDX-License-Identifier: Apache-2.0
"""Receive the Pluto 8 MSPS FPGA's little-endian slots over USB IIO."""

from contextlib import contextmanager
from pathlib import Path
import os
from struct import Struct
import sys
import time
import traceback

from doctor import choose_usb
from .records import DATA, STATUS, RECORD, RX_BAD_CRC

LO = {37: 2_402_000_000, 38: 2_426_000_000, 39: 2_480_000_000}
# btle_regs.h: seq, channel, CRC flags, size, best phase, ticks, epoch, PDU, pad.
SLOT = Struct("<IBBBBQI42s2x")


def normalize(raw, channel, drops=0):
    """Bridge native 16 MHz slots to our file/host format with 10 ns ticks."""
    if len(raw) != SLOT.size:
        raise ValueError("truncated ble-adv-rx slot")
    seq, ch, flags, size, phase, ticks, epoch, data = SLOT.unpack(raw)
    if ch != channel or size > 42 or phase > 7:
        raise ValueError(f"unexpected slot header: ch={ch} size={size} phase={phase}")
    kind = STATUS if size == 0 else DATA if flags == 3 else RX_BAD_CRC
    return RECORD.pack(1, kind, ch, size, seq, (ticks * 25 + 2) // 4,
                       drops, data, b"\0\0")


def _write(attr, expected, *, tolerance_hz=0):
    attr.value = str(expected)
    actual = attr.value.strip()
    if tolerance_hz and actual.isdecimal() and abs(int(actual) - int(expected)) <= tolerance_hz:
        return
    if actual != str(expected):
        raise RuntimeError(f"IIO readback mismatch: expected {expected}, got {actual}")


def _attr(device, channel, name, output=False):
    ch = device.find_channel(channel, output)
    if ch is None or name not in ch.attrs:
        raise RuntimeError(f"missing {device.name}/{channel}/{name}")
    return ch.attrs[name]


@contextmanager
def tune(phy, rx, channel):
    """Set a fixed RX channel. Restore RX controls on failure or exit. Never enable TX."""
    # The AD9363 fractional synthesizer reports 2,401,999,998 Hz after a
    # 2,402,000,000 Hz request on the Nano. Only the RX LO has this allowance.
    rx_lo = _attr(phy, "altvoltage0", "frequency", True)
    settings = [
        (_attr(phy, "voltage0", "sampling_frequency"), 8_000_000),
        (_attr(phy, "voltage0", "rf_bandwidth"), 2_000_000),
        (_attr(phy, "voltage0", "gain_control_mode"), "fast_attack"),
        (rx_lo, LO[channel]),
    ]
    powerdown = _attr(phy, "altvoltage1", "powerdown", True)
    previous = [attr.value.strip() for attr, _ in settings]
    selector = rx.attrs["channel"]
    old_channel = selector.value.strip()
    # Claim the channel first. The kernel refuses changes during an active capture.
    _write(selector, channel)
    changed = []
    try:
        _write(powerdown, 1)
        for (attr, value), old in zip(settings, previous):
            if old != str(value):
                changed.append((attr, old))
                _write(attr, value, tolerance_hz=10 if attr is rx_lo else 0)
        time.sleep(0.010)
        if powerdown.value.strip() != "1":
            raise RuntimeError("TX LO is not powered down")
        yield
    finally:
        for attr, old in changed + [(selector, old_channel)]:
            try:
                _write(attr, old, tolerance_hz=10 if attr is rx_lo else 0)
            except (OSError, RuntimeError) as exc:
                print(f"Warning: restoring RX setting failed: {exc}", file=sys.stderr)


def _stream(buf, rx, channel, duration_s=None):
    # pylibiio 0.26 closes a buffer on its last reference. An exception in
    # refill() or in a health check can retain it via traceback frame locals,
    # keeping the device busy while tune() restores the previous channel.
    try:
        yield from _read_slots(buf, rx, channel, duration_s)
    except (Exception, KeyboardInterrupt) as exc:
        traceback.clear_frames(exc.__traceback__)
        raise
    finally:
        del buf


def _read_slots(buf, rx, channel, duration_s):
    last_check = 0.
    drops = 0
    deadline = None if duration_s is None else time.monotonic() + duration_s
    while True:
        buf.refill()
        block = buf.read()
        if not block or len(block) % SLOT.size:
            raise RuntimeError(f"bad IIO transfer size {len(block)}")
        now = time.monotonic()
        done = deadline is not None and now >= deadline
        if done or now - last_check >= 1.0:
            last_check = now
            values = {k: int(rx.attrs[k].value) for k in
                      ("queue_drops", "host_drops", "iq_overflows", "fault", "io_errors")}
            if values["fault"] or values["io_errors"] or values["iq_overflows"]:
                raise RuntimeError(f"unreliable FPGA receiver: {values}")
            drops = (values["queue_drops"] + values["host_drops"]) & 0xFFFFFFFF
        for offset in range(0, len(block), SLOT.size):
            yield normalize(block[offset:offset + SLOT.size], channel, drops)
        if done:
            return


@contextmanager
def pluto_records(uri, channel, *, duration_s=None):
    if channel not in LO:
        raise ValueError("expected CH37, CH38 or CH39")
    native = Path(sys.prefix) / "iio" / "Windows-VS-2019-x64"
    if sys.platform == "win32" and native.is_dir():
        os.environ["PATH"] = str(native) + os.pathsep + os.environ["PATH"]
    import iio

    uri = uri or choose_usb(iio.scan_contexts())
    ctx = iio.Context(uri)
    ctx.set_timeout(4000)
    rx = ctx.find_device("ble-adv-rx")
    phy = ctx.find_device("ad9361-phy")
    if phy is None or rx is None:
        raise RuntimeError(f"{uri}: need ad9361-phy and ble-adv-rx. Found "
                           f"{[d.name for d in ctx.devices]}. Check doctor.py. "
                           "For the UIO firmware use --ndjson.")
    required = {"channel", "queue_drops", "host_drops", "fault", "io_errors", "iq_overflows"}
    if not required.issubset(rx.attrs):
        raise RuntimeError("incompatible ble-adv-rx driver")
    scan = rx.find_channel("count0", False)
    if scan is None:
        raise RuntimeError("missing in_count0 scan channel")
    scan.enabled = True
    try:
        if rx.sample_size != SLOT.size:
            raise RuntimeError(f"expected one 64-byte slot, got {rx.sample_size} bytes")
        with tune(phy, rx, channel):
            # Idle heartbeat every 100 ms bounds wait for a block. No raw IQ transfer.
            buf = iio.Buffer(rx, 4, False)
            stream = _stream(buf, rx, channel, duration_s)
            try:
                yield stream
            finally:
                stream.close()
                del buf  # release the buffer before restoring PHY attributes
    finally:
        scan.enabled = False
